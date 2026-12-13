"""Dataset version -> typed `InsightScanPlan`.

The scan has no free-text interface: PRISM looks at the profiled column
registry and proposes a bounded default scan. Every choice it makes on the
user's behalf is recorded, and the columns it keeps out are named up front. Like
the other two planners this one refuses to guess - a dataset with no usable
measure yields an abstention rather than an empty scan.
"""

from __future__ import annotations

from ..config import Settings
from ..schemas import NUMERIC_TYPES, TEMPORAL_TYPES, ColumnRole, DatasetVersion, SemanticColumn
from . import INSIGHT_KINDS
from .schemas import InsightKind, InsightScanPlan, InsightScanProposal


def _resolve(dv: DatasetVersion, reference: str) -> SemanticColumn | None:
    """Match a column reference to exactly one registered column, or None."""
    ref = reference.strip()
    if not ref:
        return None
    for column in dv.columns:
        if column.id == ref:
            return column
    lowered = ref.lower()
    exact = [c for c in dv.columns if c.name.lower() == lowered]
    if len(exact) == 1:
        return exact[0]
    terms = {t for t in lowered.replace("_", " ").replace("-", " ").split() if len(t) >= 3}
    partial = [
        c
        for c in dv.columns
        if lowered in c.name.lower()
        or any(term in c.name.lower().replace("_", " ") for term in terms)
    ]
    return partial[0] if len(partial) == 1 else None


def _is_identifier_like(column: SemanticColumn, rows: int) -> bool:
    if column.role is ColumnRole.IDENTIFIER:
        return True
    return bool(rows and column.dtype in NUMERIC_TYPES and column.distinct_count == rows)


def eligible_measures(dv: DatasetVersion, settings: Settings) -> list[SemanticColumn]:
    """Numeric columns a scan can aggregate or correlate."""
    measures: list[SemanticColumn] = []
    for column in dv.columns:
        if column.dtype not in NUMERIC_TYPES:
            continue
        if _is_identifier_like(column, dv.rows):
            continue
        if column.null_count and column.null_count >= dv.rows:
            continue
        measures.append(column)
    return measures[: settings.insight_max_measures]


def eligible_dimensions(
    dv: DatasetVersion, settings: Settings, max_groups: int
) -> list[SemanticColumn]:
    """Low-cardinality columns a scan can group by, smallest first.

    Only dimensions with between 2 and `max_groups` levels qualify, because a
    high-cardinality group column would blow up the candidate count and produce
    under-powered groups.
    """
    dimensions: list[SemanticColumn] = []
    for column in dv.columns:
        if column.dtype in TEMPORAL_TYPES:
            continue
        if column.role is ColumnRole.IDENTIFIER:
            continue
        distinct = column.distinct_count
        if distinct is None or distinct < 2 or distinct > max_groups:
            continue
        dimensions.append(column)
    dimensions.sort(key=lambda c: (c.distinct_count or 0, c.name))
    return dimensions[: settings.insight_max_dimensions]


def temporal_columns(dv: DatasetVersion) -> list[SemanticColumn]:
    return [c for c in dv.columns if c.dtype in TEMPORAL_TYPES]


def propose_scan_plan(
    dv: DatasetVersion,
    *,
    settings: Settings,
    kinds: list[str] | None = None,
    temporal_column: str | None = None,
    measure_columns: list[str] | None = None,
    dimension_columns: list[str] | None = None,
    min_group_size: int | None = None,
    alpha: float | None = None,
    max_insights: int | None = None,
    max_dimensions: int | None = None,
    max_groups: int | None = None,
    description: str | None = None,
) -> InsightScanProposal:
    """Propose a bounded default scan for a dataset version."""
    if dv.rows < settings.insight_min_rows:
        return InsightScanProposal(
            outcome="abstain",
            reason=(
                f"This dataset version has {dv.rows:,} row(s); a scan needs at least "
                f"{settings.insight_min_rows:,} to validate sample sizes."
            ),
        )

    auto: list[str] = []
    withheld: list[str] = []

    # --- which kinds can this dataset support? --------------------------
    temporal = temporal_columns(dv)
    all_measures = eligible_measures(dv, settings)
    groups = max_groups or settings.insight_max_groups
    all_dimensions = eligible_dimensions(dv, settings, groups)

    requested_kinds: list[InsightKind]
    if kinds:
        requested_kinds = [k for k in INSIGHT_KINDS if k in set(kinds)]
        unknown = sorted(set(kinds) - set(INSIGHT_KINDS))
        if unknown:
            return InsightScanProposal(
                outcome="abstain",
                reason=f"Unknown insight kind(s): {', '.join(unknown)}.",
            )
    else:
        requested_kinds = list(INSIGHT_KINDS)

    supported: list[InsightKind] = []
    for kind in requested_kinds:
        if kind == "period_change" and not temporal:
            withheld.append("period_change: no date/datetime column to order periods.")
            continue
        if kind == "outlier_group" and not all_dimensions:
            withheld.append("outlier_group: no low-cardinality dimension to group by.")
            continue
        if kind == "distribution" and not (all_measures or all_dimensions):
            withheld.append("distribution: no numeric measure or dimension to describe.")
            continue
        if kind == "correlation" and len(all_measures) < 2:
            withheld.append("correlation: fewer than two numeric measures.")
            continue
        supported.append(kind)

    if not supported:
        return InsightScanProposal(
            outcome="abstain",
            reason=(
                "This dataset version supports no insight kind. "
                + " ".join(withheld)
            ),
            withheld=withheld,
        )
    if supported != requested_kinds:
        auto.append("Scan kinds narrowed to what the dataset supports: " + ", ".join(supported) + ".")

    # --- temporal column ------------------------------------------------
    resolved_temporal: str | None = None
    if "period_change" in supported:
        if temporal_column:
            column = _resolve(dv, temporal_column)
            if column is None or column.dtype not in TEMPORAL_TYPES:
                return InsightScanProposal(
                    outcome="clarify",
                    question=(
                        f"'{temporal_column}' is not a date/datetime column. Which column "
                        "orders the data in time?"
                    ),
                )
            resolved_temporal = column.id
        else:
            resolved_temporal = temporal[0].id
            auto.append(
                f"Temporal column '{temporal[0].name}' used to split the scan into "
                "an earlier and a later period."
            )

    # --- measures -------------------------------------------------------
    measures: list[SemanticColumn]
    if measure_columns:
        measures = []
        for reference in measure_columns:
            column = _resolve(dv, reference)
            if column is None:
                return InsightScanProposal(
                    outcome="clarify",
                    question=f"No column matches measure '{reference}'.",
                    withheld=withheld,
                )
            measures.append(column)
    else:
        measures = all_measures
        if measures:
            auto.append(
                f"Measures: {', '.join(c.name for c in measures[:6])}"
                + ("…" if len(measures) > 6 else "")
                + "."
            )

    # --- dimensions -----------------------------------------------------
    dimensions: list[SemanticColumn]
    if dimension_columns:
        dimensions = []
        for reference in dimension_columns:
            column = _resolve(dv, reference)
            if column is None:
                return InsightScanProposal(
                    outcome="clarify",
                    question=f"No column matches dimension '{reference}'.",
                    withheld=withheld,
                )
            dimensions.append(column)
    else:
        dimensions = all_dimensions
        if dimensions:
            auto.append(
                "Dimensions (lowest cardinality first): "
                + ", ".join(f"{c.name} ({c.distinct_count})" for c in dimensions)
                + "."
            )

    excluded_measure_names = {
        c.name for c in dv.columns
        if c.dtype in NUMERIC_TYPES and c not in measures
    }
    for column in dv.columns:
        if column.dtype in TEMPORAL_TYPES and column.id != resolved_temporal:
            withheld.append(f"{column.name}: temporal column kept out of measures.")
    if excluded_measure_names and measure_columns:
        withheld.append(
            "Other numeric columns were not requested: "
            + ", ".join(sorted(excluded_measure_names)) + "."
        )

    resolved_min_group = min_group_size or settings.insight_default_min_group_size
    resolved_alpha = alpha if alpha is not None else settings.insight_default_alpha
    resolved_max_insights = max_insights or settings.insight_max_results
    resolved_max_dimensions = max_dimensions or settings.insight_max_dimensions
    resolved_max_groups = groups

    plan = InsightScanPlan(
        dataset_version=dv.id,
        kinds=supported,
        temporal_column=resolved_temporal,
        measure_columns=[c.id for c in measures],
        dimension_columns=[c.id for c in dimensions],
        min_group_size=resolved_min_group,
        alpha=resolved_alpha,
        max_insights=resolved_max_insights,
        max_dimensions=resolved_max_dimensions,
        max_groups=resolved_max_groups,
        description=description or "Autonomous insight scan",
    )

    # Imported here to avoid a planner <-> validator import cycle at import time.
    from .validator import validate_scan_plan

    issues = validate_scan_plan(plan, dv, settings)
    errors = [issue for issue in issues if issue.is_error]
    if errors:
        return InsightScanProposal(
            outcome="abstain",
            temporal_column=resolved_temporal,
            auto_decisions=auto,
            withheld=withheld,
            reason=(
                "The proposed scan is not runnable: "
                + "; ".join(issue.message for issue in errors)
            ),
        )

    return InsightScanProposal(
        outcome="plan",
        plan=plan,
        temporal_column=resolved_temporal,
        auto_decisions=auto,
        withheld=withheld,
    )
