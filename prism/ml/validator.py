"""Independent validation for a `TrainPlan`.

A training run only happens when this validator reports zero errors, so a
proposal - whether hand-written or generated - cannot smuggle in an unusable
target, a leakage-shaped feature set or an unbounded search. Issues carry stable
codes so the API and UI can react to them.
"""

from __future__ import annotations

from ..config import Settings
from ..schemas import TEMPORAL_TYPES, DatasetVersion, ValidationIssue
from . import catalog, features
from .schemas import TrainPlan

# Columns that tend to encode the answer rather than predict it.
LEAKAGE_NAME_HINTS = (
    "target", "label", "outcome", "result", "churn", "converted", "response",
)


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


def validate_train_plan(
    plan: TrainPlan, dv: DatasetVersion, settings: Settings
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

    _validate_target(plan, dv, issues)
    selection = _validate_features(plan, dv, settings, issues)
    _validate_split(plan, dv, issues)
    _validate_search(plan, dv, settings, issues)
    if plan.subgroup_column:
        sub = dv.column(plan.subgroup_column)
        if sub is None:
            issues.error(
                "UNKNOWN_SUBGROUP_COLUMN",
                f"Subgroup column '{plan.subgroup_column}' does not exist in {dv.id}.",
                "subgroup_column",
            )
        elif sub.id == plan.target_column:
            issues.error(
                "SUBGROUP_IS_TARGET",
                "The subgroup column cannot also be the target.",
                "subgroup_column",
            )

    if not selection.feature_ids:
        issues.error(
            "NO_FEATURES",
            "No usable feature columns remain after excluding identifiers, the target "
            "and high-cardinality text. Add a feature explicitly or choose another target.",
            "feature_columns",
        )
    for warning in selection.warnings:
        issues.warn("FEATURE_WITHHELD", warning, "feature_columns")

    if dv.rows > settings.ml_max_rows:
        issues.error(
            "TOO_MANY_ROWS",
            f"This dataset version has {dv.rows:,} rows, above the "
            f"{settings.ml_max_rows:,} row training bound. Upload or select a smaller "
            "dataset version.",
            "dataset_version",
        )

    return issues.items


def _validate_target(plan: TrainPlan, dv: DatasetVersion, issues: _Issues) -> None:
    column = dv.column(plan.target_column)
    if column is None:
        issues.error(
            "UNKNOWN_TARGET",
            f"Target column '{plan.target_column}' does not exist in {dv.id}.",
            "target_column",
        )
        return
    for message in features.target_issues(dv, plan):
        issues.error("INVALID_TARGET", message, "target_column")
    for hint in LEAKAGE_NAME_HINTS:
        if hint in column.name.lower():
            issues.warn(
                "TARGET_NAME_HINT",
                f"'{column.name}' looks like a label; confirm it is the outcome you want "
                "to predict and not a derived duplicate of another column.",
                "target_column",
            )
            break


def _validate_features(
    plan: TrainPlan, dv: DatasetVersion, settings: Settings, issues: _Issues
) -> features.FeatureSelection:
    if plan.target_column in plan.feature_columns:
        issues.error(
            "TARGET_IN_FEATURES",
            f"The target '{plan.target_column}' cannot also be a feature.",
            "feature_columns",
        )

    seen: set[str] = set()
    for column_id in plan.feature_columns:
        if column_id in seen:
            issues.warn(
                "DUPLICATE_FEATURE", f"Feature '{column_id}' is listed more than once.",
                "feature_columns",
            )
        seen.add(column_id)
        if dv.column(column_id) is None:
            issues.error(
                "UNKNOWN_FEATURE",
                f"Feature column '{column_id}' does not exist in {dv.id}.",
                "feature_columns",
            )
    for column_id in plan.exclude_columns:
        if dv.column(column_id) is None:
            issues.error(
                "UNKNOWN_COLUMN",
                f"Excluded column '{column_id}' does not exist in {dv.id}.",
                "exclude_columns",
            )
    overlap = seen & set(plan.exclude_columns)
    if overlap:
        issues.warn(
            "FEATURE_ALSO_EXCLUDED",
            f"Column(s) {sorted(overlap)} are both requested and excluded; the "
            "exclusion wins.",
            "exclude_columns",
        )

    if plan.max_features is not None and plan.max_features < 1:
        issues.error("INVALID_MAX_FEATURES", "max_features must be >= 1.", "max_features")

    return features.select_features(dv, plan, settings)


def _validate_split(plan: TrainPlan, dv: DatasetVersion, issues: _Issues) -> None:
    spec = plan.split
    if not 0.05 <= spec.test_size <= 0.6:
        issues.error(
            "INVALID_TEST_SIZE",
            "split.test_size must be between 0.05 and 0.6.",
            "split.test_size",
        )

    if spec.strategy == "group":
        if not spec.group_column:
            issues.error(
                "MISSING_GROUP_COLUMN",
                "strategy 'group' requires split.group_column.",
                "split.group_column",
            )
        else:
            column = dv.column(spec.group_column)
            if column is None:
                issues.error(
                    "UNKNOWN_COLUMN",
                    f"Group column '{spec.group_column}' does not exist.",
                    "split.group_column",
                )
            elif spec.group_column == plan.target_column:
                issues.error(
                    "GROUP_IS_TARGET",
                    "The group column cannot also be the target.",
                    "split.group_column",
                )
            elif column.distinct_count is not None and column.distinct_count < 2:
                issues.error(
                    "GROUP_SINGLE_VALUE",
                    f"Group column '{column.name}' has a single value, so no split is possible.",
                    "split.group_column",
                )

    if spec.strategy == "time":
        if not spec.time_column:
            issues.error(
                "MISSING_TIME_COLUMN",
                "strategy 'time' requires split.time_column.",
                "split.time_column",
            )
        else:
            column = dv.column(spec.time_column)
            if column is None:
                issues.error(
                    "UNKNOWN_COLUMN",
                    f"Time column '{spec.time_column}' does not exist.",
                    "split.time_column",
                )
            elif column.dtype not in TEMPORAL_TYPES:
                issues.error(
                    "TIME_COLUMN_NOT_TEMPORAL",
                    f"Time column '{column.name}' is {column.dtype.value}; a date/datetime "
                    "column is required.",
                    "split.time_column",
                )

    if spec.strategy == "stratified" and plan.task != "classification":
        issues.warn(
            "STRATIFY_ON_REGRESSION",
            "Stratified splitting applies to classification; a plain random split is "
            "used for regression.",
            "split.strategy",
        )

    if spec.strategy == "random" and plan.task == "classification":
        column = dv.column(plan.target_column)
        if column is not None and column.distinct_count is not None and column.distinct_count <= 20:
            issues.warn(
                "CONSIDER_STRATIFY",
                "For a classification target, strategy 'stratified' keeps the class "
                "balance stable across the split.",
                "split.strategy",
            )


def _validate_search(
    plan: TrainPlan, dv: DatasetVersion, settings: Settings, issues: _Issues
) -> None:
    if not settings.ml_min_cv_folds <= plan.cv_folds <= settings.ml_max_cv_folds:
        issues.error(
            "INVALID_CV_FOLDS",
            f"cv_folds must be between {settings.ml_min_cv_folds} and "
            f"{settings.ml_max_cv_folds}.",
            "cv_folds",
        )

    if plan.primary_metric is not None and plan.primary_metric not in catalog.metric_keys(plan.task):
        issues.error(
            "UNKNOWN_METRIC",
            f"Metric '{plan.primary_metric}' is not available for {plan.task}. "
            f"Available: {', '.join(sorted(catalog.metric_keys(plan.task)))}.",
            "primary_metric",
        )

    if plan.candidates:
        unknown = set(plan.candidates) - catalog.candidate_keys(plan.task)
        if unknown:
            issues.error(
                "UNKNOWN_CANDIDATE",
                f"Candidate(s) {sorted(unknown)} are not available for {plan.task}. "
                f"Available: {', '.join(sorted(catalog.candidate_keys(plan.task)))}.",
                "candidates",
            )
        if len(set(plan.candidates)) > settings.ml_max_candidates:
            issues.error(
                "TOO_MANY_CANDIDATES",
                f"The search is limited to {settings.ml_max_candidates} candidates.",
                "candidates",
            )
        elif "dummy" not in plan.candidates:
            issues.warn(
                "NO_BASELINE",
                "The dummy baseline is not in the candidate list, so there is nothing to "
                "compare the model against.",
                "candidates",
            )
