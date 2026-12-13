"""Dataset version -> typed `AnomalyPlan`.

The anomaly detector has no free-text interface: PRISM inspects the profiled
column registry and proposes a bounded default scan. Every choice it makes on
the user's behalf is recorded, and the columns it keeps out are named up front.
Like the other planners this one refuses to guess - a dataset with no numeric
column yields an abstention rather than an empty scan.
"""

from __future__ import annotations

from ..config import Settings
from ..forecast.planner import _is_identifier_like, _resolve
from ..schemas import NUMERIC_TYPES, ColumnRole, DatasetVersion, SemanticColumn
from .schemas import (
    ANOMALY_METHODS,
    METHOD_DEFAULT_THRESHOLDS,
    AnomalyPlan,
    AnomalyProposal,
    AnomalyMethod,
)


def _eligible_measures(dv: DatasetVersion) -> list[SemanticColumn]:
    """Numeric columns whose distribution can be scanned for anomalies."""
    measures: list[SemanticColumn] = []
    for column in dv.columns:
        if column.dtype not in NUMERIC_TYPES:
            continue
        if _is_identifier_like(column, dv.rows):
            continue
        if column.null_count and column.null_count >= dv.rows:
            continue
        measures.append(column)
    return measures


def _prefer_role_measures(measures: list[SemanticColumn]) -> list[SemanticColumn]:
    """Sort so columns profiled as measures come first, stably."""

    def rank(column: SemanticColumn) -> int:
        return 0 if column.role is ColumnRole.MEASURE else 1

    return sorted(measures, key=rank)


def propose_anomaly_plan(
    dv: DatasetVersion,
    *,
    settings: Settings,
    column: str | None = None,
    method: str | None = None,
    threshold: float | None = None,
    group_by: list[str] | None = None,
    filters: list | None = None,
    limit: int | None = None,
    description: str | None = None,
) -> AnomalyProposal:
    """Propose a bounded default anomaly scan for a dataset version."""
    if dv.rows < settings.anomaly_min_rows:
        return AnomalyProposal(
            outcome="abstain",
            reason=(
                f"This dataset version has {dv.rows:,} row(s); an anomaly scan needs at "
                f"least {settings.anomaly_min_rows:,} to estimate a robust spread."
            ),
        )

    auto: list[str] = []
    withheld: list[str] = []

    # --- scanned column -------------------------------------------------
    if column:
        resolved_column = _resolve(dv, column)
        if resolved_column is None:
            return AnomalyProposal(
                outcome="abstain",
                reason=f"No column matches '{column}'.",
                withheld=withheld,
            )
    else:
        measures = _prefer_role_measures(_eligible_measures(dv))
        if not measures:
            return AnomalyProposal(
                outcome="abstain",
                reason="This dataset version has no numeric column to scan for anomalies.",
                withheld=["anomaly: no numeric measure."],
            )
        resolved_column = measures[0]
        auto.append(f"Numeric column '{resolved_column.name}' selected to scan for anomalies.")

    for other in _eligible_measures(dv):
        if other.id != resolved_column.id:
            withheld.append(f"{other.name}: numeric but not the selected column.")

    # --- method / threshold ---------------------------------------------
    resolved_method: AnomalyMethod = method if method in ANOMALY_METHODS else "mad"
    if method is None:
        auto.append(
            f"Method '{resolved_method}' chosen by default as a robust, "
            "distribution-light detector."
        )
    elif method not in ANOMALY_METHODS:
        auto.append(f"Method '{resolved_method}' used as the default.")

    resolved_threshold = (
        threshold if threshold is not None else METHOD_DEFAULT_THRESHOLDS.get(resolved_method, 3.0)
    )
    if threshold is None:
        auto.append(
            f"Threshold {resolved_threshold:g} used, the default sensitivity for "
            f"'{resolved_method}'."
        )

    # --- single optional grouping column --------------------------------
    resolved_groups: list[str] = []
    for reference in group_by or []:
        group_column = _resolve(dv, reference)
        if group_column is None:
            return AnomalyProposal(
                outcome="abstain",
                reason=f"No column matches group '{reference}'.",
                withheld=withheld,
            )
        resolved_groups.append(group_column.id)
    if resolved_groups:
        group_column = dv.column(resolved_groups[0])
        auto.append(
            f"Anomalies computed within each value of "
            f"'{group_column.name if group_column else resolved_groups[0]}'."
        )

    plan = AnomalyPlan(
        dataset_version=dv.id,
        column=resolved_column.id,
        method=resolved_method,
        threshold=resolved_threshold,
        group_by=resolved_groups,
        filters=filters or [],
        limit=limit,
        description=description or "Univariate anomaly scan",
    )

    # Imported here to avoid a planner <-> validator import cycle at import time.
    from .validator import validate_anomaly_plan

    issues = validate_anomaly_plan(plan, dv, settings)
    errors = [issue for issue in issues if issue.is_error]
    if errors:
        return AnomalyProposal(
            outcome="abstain",
            column=resolved_column.id,
            auto_decisions=auto,
            withheld=withheld,
            reason=(
                "The proposed anomaly scan is not runnable: "
                + "; ".join(issue.message for issue in errors)
            ),
        )

    return AnomalyProposal(
        outcome="plan",
        plan=plan,
        column=resolved_column.id,
        auto_decisions=auto,
        withheld=withheld,
    )
