"""Independent validation for a `ScenarioPlan`.

A scenario only runs when this validator reports zero errors, so a plan -
whether generated or hand-written - cannot smuggle in a measure with no signal,
an unbounded grouping, or an adjustment that is missing, misdirected or out of
range. Issues carry stable codes so the API and the UI can react to them.

Design decisions (documented here because they are policy, not mechanics):

* A scenario groups by at most ``_MAX_GROUP_COLUMNS`` (2) columns. Requesting
  more than that is rejected outright; requesting 2 is allowed but also rejected
  when the grouping could produce more than ``settings.scenario_max_groups``
  distinct groups (estimated from the profile's distinct counts).
* For mode "pct" the value must satisfy ``-1 < value <= scenario_max_relative_delta``
  (a "-100%" floor and a ceiling on the relative move). For mode "absolute" any
  finite value is accepted. In either mode a value of exactly 0 is rejected,
  because a zero adjustment would make the scenario identical to the base.
"""

from __future__ import annotations

import math

from ..config import Settings
from ..forecast.planner import _is_identifier_like
from ..schemas import NUMERIC_TYPES, DatasetVersion, ValidationIssue
from .schemas import ADJUSTMENT_MODES, SCENARIO_AGGS, ScenarioPlan

# A scenario groups by at most this many columns. Higher-dimension groupings
# explode the output cardinality without adding scenario signal.
_MAX_GROUP_COLUMNS = 2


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


def validate_scenario_plan(
    plan: ScenarioPlan, dv: DatasetVersion, settings: Settings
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

    if dv.rows > settings.scenario_max_rows:
        issues.error(
            "TOO_MANY_ROWS",
            f"This dataset version has {dv.rows:,} rows, above the "
            f"{settings.scenario_max_rows:,} row scenario bound.",
            "dataset_version",
        )

    _validate_measure(plan, dv, issues)
    _validate_aggregation(plan, issues)
    _validate_group(plan, dv, settings, issues)
    _validate_adjustment(plan, dv, settings, issues)

    return issues.items


def _validate_measure(plan: ScenarioPlan, dv: DatasetVersion, issues: _Issues) -> None:
    if not plan.measure_column:
        issues.error(
            "MISSING_MEASURE",
            "A scenario requires a numeric measure to adjust.",
            "measure_column",
        )
        return
    column = dv.column(plan.measure_column)
    if column is None:
        issues.error(
            "UNKNOWN_MEASURE",
            f"Measure column '{plan.measure_column}' does not exist in {dv.id}.",
            "measure_column",
        )
        return
    if column.dtype not in NUMERIC_TYPES:
        issues.error(
            "MEASURE_NOT_NUMERIC",
            f"Measure '{column.name}' is {column.dtype.value}; a numeric column is required.",
            "measure_column",
        )
        return
    if _is_identifier_like(column, dv.rows):
        issues.error(
            "MEASURE_IS_IDENTIFIER",
            f"Measure '{column.name}' is unique on every row, so it carries no "
            "quantity to adjust.",
            "measure_column",
        )


def _validate_aggregation(plan: ScenarioPlan, issues: _Issues) -> None:
    if plan.aggregation not in SCENARIO_AGGS:
        issues.error(
            "INVALID_AGGREGATION",
            f"Unsupported group aggregation '{plan.aggregation}'. Available: "
            f"{', '.join(SCENARIO_AGGS)}.",
            "aggregation",
        )


def _validate_group(
    plan: ScenarioPlan, dv: DatasetVersion, settings: Settings, issues: _Issues
) -> None:
    if not plan.group_by:
        return
    if len(plan.group_by) > _MAX_GROUP_COLUMNS:
        issues.error(
            "TOO_MANY_GROUPS",
            f"A scenario groups by at most {_MAX_GROUP_COLUMNS} column(s); "
            f"{len(plan.group_by)} were requested.",
            "group_by",
        )
        return

    unknown: list[str] = []
    cardinality = 1
    for gid in plan.group_by:
        column = dv.column(gid)
        if column is None:
            unknown.append(gid)
            continue
        cardinality *= max(1, column.distinct_count or 1)
    if unknown:
        issues.error(
            "UNKNOWN_GROUP",
            f"Group column(s) do not exist in {dv.id}: {', '.join(unknown)}.",
            "group_by",
        )
        return
    if cardinality > settings.scenario_max_groups:
        issues.error(
            "TOO_MANY_GROUPS",
            f"Grouping by {', '.join(plan.group_by)} could produce up to "
            f"{cardinality:,} group(s), above the {settings.scenario_max_groups} "
            "group scenario bound.",
            "group_by",
        )


def _validate_adjustment(
    plan: ScenarioPlan, dv: DatasetVersion, settings: Settings, issues: _Issues
) -> None:
    adjustment = plan.adjustment
    if adjustment is None:
        issues.error(
            "MISSING_ADJUSTMENT",
            "A scenario requires one explicit adjustment to simulate; none was given.",
            "adjustment",
        )
        return

    if adjustment.mode not in ADJUSTMENT_MODES:
        issues.error(
            "INVALID_ADJUSTMENT_MODE",
            f"Unsupported adjustment mode '{adjustment.mode}'. Available: "
            f"{', '.join(ADJUSTMENT_MODES)}.",
            "adjustment.mode",
        )

    if not adjustment.column:
        issues.error(
            "UNKNOWN_ADJUSTMENT_COLUMN",
            "The adjustment does not name a column to adjust.",
            "adjustment.column",
        )
    elif adjustment.column != plan.measure_column:
        column = dv.column(adjustment.column)
        name = column.name if column else adjustment.column
        issues.error(
            "ADJUSTMENT_NOT_MEASURE",
            f"The adjustment targets '{name}', which is not the scenario's measure; "
            "a uniform scenario adjusts the measure column only.",
            "adjustment.column",
        )

    value = adjustment.value
    if value is None or not math.isfinite(float(value)):
        issues.error(
            "INVALID_ADJUSTMENT_VALUE",
            "The adjustment value must be a finite number.",
            "adjustment.value",
        )
        return

    if adjustment.mode == "pct":
        ceiling = settings.scenario_max_relative_delta
        if not (-1.0 < value <= ceiling):
            issues.error(
                "INVALID_ADJUSTMENT_VALUE",
                f"A percentage adjustment must be greater than -1 (a -100% floor) "
                f"and at most {ceiling:g} (a {ceiling * 100:g}% ceiling); got {value:g}.",
                "adjustment.value",
            )
    if value == 0:
        issues.error(
            "INVALID_ADJUSTMENT_VALUE",
            "The adjustment is 0, so the scenario would equal the base; "
            "provide a non-zero change.",
            "adjustment.value",
        )
