"""Independent validation for a `JoinPlan`.

A join only runs when this validator reports zero errors, so a plan - whether
generated or hand-written - cannot smuggle in a missing key, a key pair whose
types cannot be compared, an unknown side-qualified reference, an unbounded
group cardinality or a dataset version above the row bound. Issues carry stable
codes so the API and the UI can react to them.
"""

from __future__ import annotations

from ..config import Settings
from ..schemas import NUMERIC_TYPES, DatasetVersion, ValidationIssue
from .schemas import JOIN_AGGS, JOIN_HOWS, SIDES, JoinPlan, parse_ref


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


def validate_join_plan(
    plan: JoinPlan,
    left_dv: DatasetVersion,
    right_dv: DatasetVersion,
    settings: Settings,
) -> list[ValidationIssue]:
    """Return all validation issues. Execution requires zero errors."""
    issues = _Issues()

    if plan.left_version == plan.right_version:
        issues.error(
            "SAME_VERSION",
            "A join needs two different dataset versions; both sides point at "
            f"'{plan.left_version}'.",
            "left_version",
        )

    _validate_keys(plan, left_dv, right_dv, issues)
    _validate_how(plan, issues)
    _validate_groups(plan, left_dv, right_dv, issues)
    _validate_measure(plan, left_dv, right_dv, issues)
    _validate_bounds(plan, left_dv, right_dv, settings, issues)

    return issues.items


def _validate_keys(
    plan: JoinPlan, left_dv: DatasetVersion, right_dv: DatasetVersion, issues: _Issues
) -> None:
    if not plan.left_key:
        issues.error("MISSING_KEY", "A join requires a left key column.", "left_key")
    if not plan.right_key:
        issues.error("MISSING_KEY", "A join requires a right key column.", "right_key")

    left_column = left_dv.column(plan.left_key) if plan.left_key else None
    if plan.left_key and left_column is None:
        issues.error(
            "UNKNOWN_LEFT_KEY",
            f"Left key column '{plan.left_key}' does not exist in {left_dv.id}.",
            "left_key",
        )

    right_column = right_dv.column(plan.right_key) if plan.right_key else None
    if plan.right_key and right_column is None:
        issues.error(
            "UNKNOWN_RIGHT_KEY",
            f"Right key column '{plan.right_key}' does not exist in {right_dv.id}.",
            "right_key",
        )

    if left_column is not None and right_column is not None:
        if left_column.dtype != right_column.dtype:
            issues.error(
                "KEY_TYPE_MISMATCH",
                f"Join keys have different types: left '{left_column.name}' is "
                f"{left_column.dtype.value} but right '{right_column.name}' is "
                f"{right_column.dtype.value}.",
                "left_key",
            )


def _validate_how(plan: JoinPlan, issues: _Issues) -> None:
    if plan.how not in JOIN_HOWS:
        issues.error(
            "INVALID_HOW",
            f"Unsupported join type '{plan.how}'. Available: {', '.join(JOIN_HOWS)}.",
            "how",
        )


def _side_dataset(ref: str, left_dv: DatasetVersion, right_dv: DatasetVersion):
    """Resolve a side-qualified reference to (side, dataset, column), or a code."""
    side, column_id = parse_ref(ref)
    if side not in SIDES or not column_id:
        return None
    dv = left_dv if side == "left" else right_dv
    return side, dv, dv.column(column_id)


def _validate_groups(
    plan: JoinPlan, left_dv: DatasetVersion, right_dv: DatasetVersion, issues: _Issues
) -> None:
    for ref in plan.group_by:
        resolved = _side_dataset(ref, left_dv, right_dv)
        if resolved is None:
            issues.error(
                "GROUP_REF_MALFORMED",
                f"Group reference '{ref}' must be 'left:<column_id>' or 'right:<column_id>'.",
                "group_by",
            )
            continue
        _side, dv, column = resolved
        if column is None:
            issues.error(
                "UNKNOWN_GROUP",
                f"Group reference '{ref}' names a column that does not exist in {dv.id}.",
                "group_by",
            )


def _validate_measure(
    plan: JoinPlan, left_dv: DatasetVersion, right_dv: DatasetVersion, issues: _Issues
) -> None:
    if plan.aggregation not in JOIN_AGGS:
        issues.error(
            "INVALID_AGGREGATION",
            f"Unsupported aggregation '{plan.aggregation}'. Available: {', '.join(JOIN_AGGS)}.",
            "aggregation",
        )
    if plan.measure is None:
        return
    resolved = _side_dataset(plan.measure, left_dv, right_dv)
    if resolved is None:
        issues.error(
            "INVALID_MEASURE_REF",
            f"Measure reference '{plan.measure}' must be 'left:<column_id>' or "
            "'right:<column_id>'.",
            "measure",
        )
        return
    _side, dv, column = resolved
    if column is None:
        issues.error(
            "INVALID_MEASURE_REF",
            f"Measure reference '{plan.measure}' names a column that does not exist in {dv.id}.",
            "measure",
        )
        return
    if column.dtype not in NUMERIC_TYPES:
        issues.error(
            "MEASURE_NOT_NUMERIC",
            f"Measure '{column.name}' is {column.dtype.value}; a numeric column is required.",
            "measure",
        )


def _validate_bounds(
    plan: JoinPlan,
    left_dv: DatasetVersion,
    right_dv: DatasetVersion,
    settings: Settings,
    issues: _Issues,
) -> None:
    if len(plan.group_by) > 2:
        issues.error(
            "TOO_MANY_GROUPS",
            "A join aggregation supports at most two group columns.",
            "group_by",
        )
    if left_dv.rows > settings.join_max_rows or right_dv.rows > settings.join_max_rows:
        issues.error(
            "TOO_MANY_ROWS",
            f"A join reads at most {settings.join_max_rows:,} rows per version; "
            f"left has {left_dv.rows:,} and right has {right_dv.rows:,}.",
            "left_version",
        )
    if plan.preview_limit is not None and not (
        1 <= plan.preview_limit <= settings.join_preview_rows
    ):
        issues.error(
            "INVALID_PREVIEW_LIMIT",
            f"preview_limit must be between 1 and {settings.join_preview_rows}.",
            "preview_limit",
        )
