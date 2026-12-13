"""Independent validation for a `ClusterPlan`.

A clustering only runs when this validator reports zero errors, so a plan -
whether generated or hand-written - cannot smuggle in an unknown feature, a
non-numeric feature, an identifier that carries no grouping signal, or a
cluster count outside the bounded search range. Issues carry stable codes so
the API and the UI can react to them.
"""

from __future__ import annotations

from ..config import Settings
from ..forecast.planner import _is_identifier_like
from ..schemas import NUMERIC_TYPES, DatasetVersion, ValidationIssue
from .schemas import ClusterPlan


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


def validate_cluster_plan(
    plan: ClusterPlan, dv: DatasetVersion, settings: Settings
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

    if dv.rows < settings.cluster_min_rows:
        issues.error(
            "TOO_FEW_ROWS",
            f"This dataset version has {dv.rows:,} row(s); clustering needs at least "
            f"{settings.cluster_min_rows:,} rows.",
            "dataset_version",
        )
    if dv.rows > settings.cluster_max_rows:
        issues.error(
            "TOO_MANY_ROWS",
            f"This dataset version has {dv.rows:,} rows, above the "
            f"{settings.cluster_max_rows:,} row clustering bound.",
            "dataset_version",
        )

    _validate_features(plan, dv, settings, issues)
    _validate_k(plan, settings, issues)

    return issues.items


def _validate_features(
    plan: ClusterPlan, dv: DatasetVersion, settings: Settings, issues: _Issues
) -> None:
    if not plan.features:
        issues.error(
            "NO_FEATURES",
            "A clustering requires at least one numeric feature.",
            "features",
        )
        return
    if len(plan.features) > settings.cluster_max_features:
        issues.error(
            "TOO_MANY_FEATURES",
            f"A clustering is limited to {settings.cluster_max_features} features.",
            "features",
        )
    for feature in plan.features:
        column = dv.column(feature)
        if column is None:
            issues.error(
                "UNKNOWN_FEATURE",
                f"Feature '{feature}' does not exist in {dv.id}.",
                "features",
            )
            continue
        if column.dtype not in NUMERIC_TYPES:
            issues.error(
                "FEATURE_NOT_NUMERIC",
                f"Feature '{column.name}' is {column.dtype.value}; a numeric feature "
                "is required.",
                "features",
            )
            continue
        if _is_identifier_like(column, dv.rows):
            issues.error(
                "FEATURE_IS_IDENTIFIER",
                f"Feature '{column.name}' is unique on every row, so it carries no "
                "grouping signal.",
                "features",
            )


def _validate_k(plan: ClusterPlan, settings: Settings, issues: _Issues) -> None:
    if plan.n_clusters is None:
        return
    if not (settings.cluster_min_clusters <= plan.n_clusters <= settings.cluster_max_clusters):
        issues.error(
            "INVALID_N_CLUSTERS",
            f"n_clusters must be between {settings.cluster_min_clusters} and "
            f"{settings.cluster_max_clusters}.",
            "n_clusters",
        )
