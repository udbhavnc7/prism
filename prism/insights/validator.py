"""Independent validation for an `InsightScanPlan`.

A scan only runs when this validator reports zero errors, so a plan - whether
generated or hand-written - cannot smuggle in an unbounded enumeration, a
dimension with thousands of levels, or a "significance" level that would make
every candidate look like a discovery. Issues carry stable codes so the API and
the UI can react to them.
"""

from __future__ import annotations

from ..config import Settings
from ..schemas import NUMERIC_TYPES, TEMPORAL_TYPES, DatasetVersion, ValidationIssue
from . import INSIGHT_KINDS
from .planner import _is_identifier_like
from .schemas import InsightScanPlan

# A correlation needs a pairwise sample; fewer rows than this cannot support one.
_MIN_ROWS_FOR_CORRELATION = 3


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


def validate_scan_plan(
    plan: InsightScanPlan, dv: DatasetVersion, settings: Settings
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

    if dv.rows < settings.insight_min_rows:
        issues.error(
            "TOO_FEW_ROWS",
            f"This dataset version has {dv.rows:,} row(s); a scan needs at least "
            f"{settings.insight_min_rows:,} to validate sample sizes.",
            "dataset_version",
        )
    if dv.rows > settings.insight_max_rows:
        issues.error(
            "TOO_MANY_ROWS",
            f"This dataset version has {dv.rows:,} rows, above the "
            f"{settings.insight_max_rows:,} row scanning bound.",
            "dataset_version",
        )

    kinds = _validate_kinds(plan, issues)
    _validate_temporal(plan, dv, kinds, issues)
    measures = _validate_measures(plan, dv, settings, issues)
    dimensions = _validate_dimensions(plan, dv, settings, issues)
    _validate_bounds(plan, settings, issues)

    if "period_change" in kinds and not measures:
        issues.error(
            "NO_MEASURES",
            "Period-change scanning needs at least one numeric measure.",
            "measure_columns",
        )
    if "correlation" in kinds and len(measures) < 2:
        issues.error(
            "CORRELATION_NEEDS_TWO",
            "Correlation scanning needs at least two numeric measures.",
            "measure_columns",
        )
    if "outlier_group" in kinds and (not dimensions or not measures):
        issues.error(
            "OUTLIER_NEEDS_DIMENSION",
            "Outlier-group scanning needs at least one dimension and one measure.",
            "dimension_columns",
        )
    if "distribution" in kinds and not (measures or dimensions):
        issues.error(
            "NOTHING_TO_DESCRIBE",
            "Distribution scanning needs a numeric measure or a dimension.",
            "kinds",
        )
    if dv.rows < _MIN_ROWS_FOR_CORRELATION and "correlation" in kinds:
        issues.error(
            "TOO_FEW_ROWS_FOR_CORRELATION",
            "A correlation needs at least three rows.",
            "kinds",
        )

    warn_min_group = settings.insight_default_min_group_size
    if plan.min_group_size is not None and plan.min_group_size < warn_min_group:
        issues.warn(
            "SMALL_GROUPS",
            f"A minimum group size of {plan.min_group_size} is below the recommended "
            f"{warn_min_group}; small groups give unstable statistics.",
            "min_group_size",
        )

    return issues.items


def _validate_kinds(plan: InsightScanPlan, issues: _Issues) -> list[str]:
    if not plan.kinds:
        issues.error("NO_KINDS", "Choose at least one insight kind to scan.", "kinds")
        return []
    unknown = [k for k in plan.kinds if k not in INSIGHT_KINDS]
    if unknown:
        issues.error(
            "UNKNOWN_KIND",
            f"Unknown insight kind(s): {', '.join(unknown)}. "
            f"Available: {', '.join(INSIGHT_KINDS)}.",
            "kinds",
        )
    seen: set[str] = set()
    unique: list[str] = []
    for kind in plan.kinds:
        if kind in seen:
            issues.warn("DUPLICATE_KIND", f"Kind '{kind}' is listed more than once.", "kinds")
            continue
        seen.add(kind)
        unique.append(kind)
    return unique


def _validate_temporal(
    plan: InsightScanPlan, dv: DatasetVersion, kinds: list[str], issues: _Issues
) -> None:
    needs_temporal = "period_change" in kinds or "distribution" in kinds
    if not plan.temporal_column:
        if "period_change" in kinds:
            issues.error(
                "MISSING_TEMPORAL_COLUMN",
                "Period-change scanning requires a date/datetime column.",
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
    elif column.dtype not in TEMPORAL_TYPES:
        issues.error(
            "TEMPORAL_COLUMN_NOT_TEMPORAL",
            f"Temporal column '{column.name}' is {column.dtype.value}; a date/datetime "
            "column is required.",
            "temporal_column",
        )
    elif needs_temporal and column.null_count and column.null_count >= dv.rows:
        issues.error(
            "TEMPORAL_COLUMN_ALL_NULL",
            f"Temporal column '{column.name}' is entirely null.",
            "temporal_column",
        )


def _validate_measures(
    plan: InsightScanPlan, dv: DatasetVersion, settings: Settings, issues: _Issues
) -> list[str]:
    valid: list[str] = []
    seen: set[str] = set()
    for column_id in plan.measure_columns:
        if column_id in seen:
            issues.warn("DUPLICATE_MEASURE", f"Measure '{column_id}' is listed more than once.", "measure_columns")
        seen.add(column_id)
        column = dv.column(column_id)
        if column is None:
            issues.error(
                "UNKNOWN_MEASURE",
                f"Measure column '{column_id}' does not exist in {dv.id}.",
                "measure_columns",
            )
            continue
        if column.dtype not in NUMERIC_TYPES:
            issues.error(
                "MEASURE_NOT_NUMERIC",
                f"Measure '{column.name}' is {column.dtype.value}; a numeric column is "
                "required.",
                "measure_columns",
            )
            continue
        if _is_identifier_like(column, dv.rows):
            issues.error(
                "MEASURE_IS_IDENTIFIER",
                f"Measure '{column.name}' is unique on every row, so it carries no "
                "grouping signal.",
                "measure_columns",
            )
            continue
        valid.append(column_id)
    if len(valid) > settings.insight_max_measures:
        issues.error(
            "TOO_MANY_MEASURES",
            f"A scan is limited to {settings.insight_max_measures} measures.",
            "measure_columns",
        )
    return valid


def _validate_dimensions(
    plan: InsightScanPlan, dv: DatasetVersion, settings: Settings, issues: _Issues
) -> list[str]:
    max_groups = plan.max_groups or settings.insight_max_groups
    valid: list[str] = []
    seen: set[str] = set()
    for column_id in plan.dimension_columns:
        if column_id in seen:
            issues.warn("DUPLICATE_DIMENSION", f"Dimension '{column_id}' is listed more than once.", "dimension_columns")
        seen.add(column_id)
        column = dv.column(column_id)
        if column is None:
            issues.error(
                "UNKNOWN_DIMENSION",
                f"Dimension column '{column_id}' does not exist in {dv.id}.",
                "dimension_columns",
            )
            continue
        if column.id == plan.temporal_column:
            issues.error(
                "DIMENSION_IS_TEMPORAL",
                f"'{column.name}' is the temporal column and cannot also be a dimension.",
                "dimension_columns",
            )
            continue
        distinct = column.distinct_count
        if distinct is None or distinct < 2:
            issues.error(
                "DIMENSION_SINGLE_VALUE",
                f"Dimension '{column.name}' has fewer than two levels.",
                "dimension_columns",
            )
            continue
        if distinct > max_groups:
            issues.error(
                "DIMENSION_TOO_MANY_LEVELS",
                f"Dimension '{column.name}' has {distinct} levels, above the "
                f"{max_groups}-level bound.",
                "dimension_columns",
            )
            continue
        valid.append(column_id)
    if len(valid) > settings.insight_max_dimensions:
        issues.error(
            "TOO_MANY_DIMENSIONS",
            f"A scan is limited to {settings.insight_max_dimensions} dimensions.",
            "dimension_columns",
        )
    return valid


def _validate_bounds(plan: InsightScanPlan, settings: Settings, issues: _Issues) -> None:
    if plan.min_group_size is not None and plan.min_group_size < settings.insight_min_group_size:
        issues.error(
            "MIN_GROUP_TOO_SMALL",
            f"min_group_size must be at least {settings.insight_min_group_size}.",
            "min_group_size",
        )
    if plan.alpha is not None and not (0.0 < plan.alpha <= 0.5):
        issues.error(
            "INVALID_ALPHA",
            "alpha must be greater than 0 and at most 0.5.",
            "alpha",
        )
    if plan.max_insights is not None and not 1 <= plan.max_insights <= settings.insight_max_results:
        issues.error(
            "INVALID_MAX_INSIGHTS",
            f"max_insights must be between 1 and {settings.insight_max_results}.",
            "max_insights",
        )
    if plan.max_dimensions is not None and not 1 <= plan.max_dimensions <= settings.insight_max_dimensions:
        issues.error(
            "INVALID_MAX_DIMENSIONS",
            f"max_dimensions must be between 1 and {settings.insight_max_dimensions}.",
            "max_dimensions",
        )
    if plan.max_groups is not None and not 2 <= plan.max_groups <= settings.insight_max_groups:
        issues.error(
            "INVALID_MAX_GROUPS",
            f"max_groups must be between 2 and {settings.insight_max_groups}.",
            "max_groups",
        )
