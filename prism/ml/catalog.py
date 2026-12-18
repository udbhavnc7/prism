"""The bounded candidate list and the metrics each task may use.

Keeping this catalogue declarative means the validator can reject an unknown
candidate or metric without importing sklearn, and the trainer only has to map
a key to an estimator class.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .schemas import TrainTask


@dataclass(frozen=True)
class CandidateSpec:
    key: str
    label: str
    estimator: str
    complexity: int
    params: dict[str, Any] = field(default_factory=dict)
    supports_proba: bool = False


@dataclass(frozen=True)
class MetricSpec:
    key: str
    label: str
    scorer: str | None
    higher_is_better: bool


CLASSIFICATION_CANDIDATES: tuple[CandidateSpec, ...] = (
    CandidateSpec("dummy", "Dummy (most frequent)", "dummy", 0, {"strategy": "prior"}, True),
    CandidateSpec("logistic", "Logistic regression", "logistic", 1, {"max_iter": 1000}, True),
    CandidateSpec(
        "decision_tree", "Decision tree", "decision_tree",
        2, {"max_depth": 8, "min_samples_leaf": 5}, True,
    ),
    CandidateSpec(
        "random_forest", "Random forest", "random_forest",
        3, {"n_estimators": 200, "min_samples_leaf": 2, "n_jobs": 1}, True,
    ),
    CandidateSpec(
        "gradient_boosting", "Gradient boosting", "gradient_boosting",
        4, {"max_iter": 200, "learning_rate": 0.1}, True,
    ),
)

REGRESSION_CANDIDATES: tuple[CandidateSpec, ...] = (
    CandidateSpec("dummy", "Dummy (mean)", "dummy", 0, {"strategy": "mean"}),
    CandidateSpec("linear", "Ridge regression", "linear", 1, {"alpha": 1.0}),
    CandidateSpec(
        "decision_tree", "Decision tree", "decision_tree",
        2, {"max_depth": 8, "min_samples_leaf": 5},
    ),
    CandidateSpec(
        "random_forest", "Random forest", "random_forest",
        3, {"n_estimators": 200, "min_samples_leaf": 2, "n_jobs": 1},
    ),
    CandidateSpec(
        "gradient_boosting", "Gradient boosting", "gradient_boosting",
        4, {"max_iter": 200, "learning_rate": 0.1},
    ),
)

_CANDIDATES = {
    "classification": CLASSIFICATION_CANDIDATES,
    "regression": REGRESSION_CANDIDATES,
}

DEFAULT_CLASSIFICATION_METRIC = "f1_macro"
DEFAULT_REGRESSION_METRIC = "r2"

_METRICS = {
    "classification": (
        MetricSpec("f1_macro", "Macro F1", "f1_macro", True),
        MetricSpec("balanced_accuracy", "Balanced accuracy", "balanced_accuracy", True),
        MetricSpec("accuracy", "Accuracy", "accuracy", True),
        MetricSpec("precision_macro", "Macro precision", "precision_macro", True),
        MetricSpec("recall_macro", "Macro recall", "recall_macro", True),
        MetricSpec("roc_auc", "ROC AUC (binary)", "roc_auc", True),
        MetricSpec("pr_auc", "PR AUC (binary)", "average_precision", True),
        MetricSpec("log_loss", "Log loss", "neg_log_loss", False),
        MetricSpec("brier_score", "Brier score (binary)", "neg_brier_score", False),
    ),
    "regression": (
        MetricSpec("r2", "R²", "r2", True),
        MetricSpec("mae", "MAE", "neg_mean_absolute_error", False),
        MetricSpec("rmse", "RMSE", "neg_root_mean_squared_error", False),
        MetricSpec("median_ae", "Median AE", "neg_median_absolute_error", False),
        MetricSpec("explained_variance", "Explained variance", "explained_variance", True),
        MetricSpec("mape", "MAPE", "neg_mean_absolute_percentage_error", False),
    ),
}


def candidates_for(task: TrainTask) -> tuple[CandidateSpec, ...]:
    return _CANDIDATES[task]


def candidate_keys(task: TrainTask) -> set[str]:
    return {spec.key for spec in candidates_for(task)}


def candidate_spec(task: TrainTask, key: str) -> CandidateSpec | None:
    for spec in candidates_for(task):
        if spec.key == key:
            return spec
    return None


def metrics_for(task: TrainTask) -> tuple[MetricSpec, ...]:
    return _METRICS[task]


def metric_keys(task: TrainTask) -> set[str]:
    return {spec.key for spec in metrics_for(task)}


def metric_spec(task: TrainTask, key: str) -> MetricSpec | None:
    for spec in metrics_for(task):
        if spec.key == key:
            return spec
    return None


def default_metric(task: TrainTask) -> str:
    return (
        DEFAULT_CLASSIFICATION_METRIC
        if task == "classification"
        else DEFAULT_REGRESSION_METRIC
    )


def default_candidates(task: TrainTask) -> list[str]:
    """The default search: every candidate except the boosting model.

    Boosting is available but not default-on, so a first run stays cheap and
    the extra cost of a stronger model is an explicit choice.
    """
    return [spec.key for spec in candidates_for(task) if spec.key != "gradient_boosting"]
