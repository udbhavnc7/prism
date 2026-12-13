"""Independent validation for an `AnomalyPlan`.

A scan only runs when this validator reports zero errors, so a plan - whether
generated or hand-written - cannot smuggle in an unknown method, an out-of-range
threshold, a non-numeric or identifier column, an unbounded number of groups or
an oversized report cap. Issues carry stable codes so the API and the UI can
react to them.
"""

from __future__ import annotations

from ..config import Settings
from ..forecast.planner import _is_identifier_like
from ..schemas import NUMERIC_TYPES, ColumnRole, DatasetVersion, ValidationIssue
from .schemas import ANOMALY_METHODS, AnomalyPlan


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


def validate_anomaly_plan(
    plan: AnomalyPlan, dv: DatasetVersion, settings: Settings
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

    if dv.rows < settings.anomaly_min_rows:
        issues.error(
            "TOO_FEW_ROWS",
            f"This dataset version has {dv.rows:,} row(s); an anomaly scan needs at "
            f"least {settings.anomaly_min_rows:,} to estimate a robust spread.",
            "dataset_version",
        )
    if dv.rows > settings.anomaly_max_rows:
        issues.error(
            "TOO_MANY_ROWS",
            f"This dataset version has {dv.rows:,} rows, above the "
            f"{settings.anomaly_max_rows:,} row anomaly bound.",
            "dataset_version",
        )

    _validate_column(plan, dv, issues)
    _validate_method_and_threshold(plan, settings, issues)
    _validate_group(plan, dv, settings, issues)
    _validate_limit(plan, settings, issues)

    return issues.items


def _validate_column(plan: AnomalyPlan, dv: DatasetVersion, issues: _Issues) -> None:
    if not plan.column:
        issues.error(
            "MISSING_COLUMN",
            "An anomaly scan requires a numeric column to scan.",
            "column",
        )
        return
    column = dv.column(plan.column)
    if column is None:
        issues.error(
            "UNKNOWN_COLUMN",
            f"Column '{plan.column}' does not exist in {dv.id}.",
            "column",
        )
        return
    if column.dtype not in NUMERIC_TYPES:
        issues.error(
            "COLUMN_NOT_NUMERIC",
            f"Column '{column.name}' is {column.dtype.value}; a numeric column is required.",
            "column",
        )
        return
    if _is_identifier_like(column, dv.rows):
        issues.error(
            "COLUMN_IS_IDENTIFIER",
            f"Column '{column.name}' is unique on every row, so it carries no "
            "distribution to scan for anomalies.",
            "column",
        )


def _validate_method_and_threshold(
    plan: AnomalyPlan, settings: Settings, issues: _Issues
) -> None:
    if plan.method not in ANOMALY_METHODS:
        issues.error(
            "INVALID_METHOD",
            f"Unsupported anomaly method '{plan.method}'. Available: "
            f"{', '.join(ANOMALY_METHODS)}.",
            "method",
        )
    if plan.threshold is not None and not (
        settings.anomaly_min_threshold <= plan.threshold <= settings.anomaly_max_threshold
    ):
        issues.error(
            "INVALID_THRESHOLD",
            f"threshold must be between {settings.anomaly_min_threshold:g} and "
            f"{settings.anomaly_max_threshold:g}.",
            "threshold",
        )


def _validate_group(
    plan: AnomalyPlan, dv: DatasetVersion, settings: Settings, issues: _Issues
) -> None:
    if not plan.group_by:
        return
    if len(plan.group_by) > 1:
        issues.error(
            "TOO_MANY_GROUPS",
            "An anomaly scan supports at most one grouping column.",
            "group_by",
        )
        return

    group_id = plan.group_by[0]
    column = dv.column(group_id)
    if column is None:
        issues.error(
            "UNKNOWN_GROUP",
            f"Group column '{group_id}' does not exist in {dv.id}.",
            "group_by",
        )
        return
    if column.role not in (ColumnRole.DIMENSION, ColumnRole.TEMPORAL):
        issues.error(
            "GROUP_NOT_CATEGORICAL_OR_TEMPORAL",
            f"Group column '{column.name}' is a {column.role.value}; a categorical "
            "dimension or a temporal column is required.",
            "group_by",
        )
        return
    distinct = column.distinct_count
    if distinct is not None and distinct > settings.anomaly_max_groups:
        issues.error(
            "GROUP_TOO_HIGH_CARDINALITY",
            f"Group column '{column.name}' has {distinct} distinct value(s), above the "
            f"{settings.anomaly_max_groups} group bound.",
            "group_by",
        )


def _validate_limit(plan: AnomalyPlan, settings: Settings, issues: _Issues) -> None:
    if plan.limit is not None and not (1 <= plan.limit <= settings.anomaly_max_results):
        issues.error(
            "INVALID_LIMIT",
            f"limit must be between 1 and {settings.anomaly_max_results}.",
            "limit",
        )
