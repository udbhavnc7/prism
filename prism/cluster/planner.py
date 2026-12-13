"""Dataset version -> typed `ClusterPlan`.

The clusterer has no free-text interface: PRISM inspects the profiled column
registry and proposes a bounded default plan. Every choice it makes on the
user's behalf is recorded, and the columns it keeps out are named up front.
Like the other planners this one refuses to guess - a dataset with no usable
numeric feature yields an abstention rather than an empty clustering.
"""

from __future__ import annotations

from ..config import Settings
from ..forecast.planner import _is_identifier_like, _resolve
from ..schemas import NUMERIC_TYPES, ColumnRole, DatasetVersion, SemanticColumn
from .schemas import ClusterPlan, ClusterProposal


def eligible_features(dv: DatasetVersion) -> list[SemanticColumn]:
    """Numeric, non-identifier columns a clustering can be built from."""
    features: list[SemanticColumn] = []
    for column in dv.columns:
        if column.dtype not in NUMERIC_TYPES:
            continue
        if _is_identifier_like(column, dv.rows):
            continue
        features.append(column)
    return features


def _prefer_measures(features: list[SemanticColumn]) -> list[SemanticColumn]:
    """Sort so measure-role columns come first, then stable original order."""

    def rank(column: SemanticColumn) -> int:
        return 0 if column.role is ColumnRole.MEASURE else 1

    return sorted(features, key=rank)


def propose_cluster_plan(
    dv: DatasetVersion,
    *,
    settings: Settings,
    features: list[str] | None = None,
    n_clusters: int | None = None,
    filters: list | None = None,
    description: str | None = None,
) -> ClusterProposal:
    """Propose a bounded default clustering for a dataset version."""
    if dv.rows < settings.cluster_min_rows:
        return ClusterProposal(
            outcome="abstain",
            reason=(
                f"This dataset version has {dv.rows:,} row(s); clustering needs at "
                f"least {settings.cluster_min_rows:,} rows."
            ),
        )

    auto: list[str] = []
    withheld: list[str] = []

    # --- features -------------------------------------------------------
    available = eligible_features(dv)
    if features:
        resolved: list[SemanticColumn] = []
        for reference in features:
            column = _resolve(dv, reference)
            if column is None:
                return ClusterProposal(
                    outcome="clarify",
                    question=f"No column matches feature '{reference}'.",
                    withheld=withheld,
                )
            if column.dtype not in NUMERIC_TYPES or _is_identifier_like(column, dv.rows):
                return ClusterProposal(
                    outcome="clarify",
                    question=(
                        f"'{column.name}' is not a usable numeric feature. Which numeric "
                        "column should be clustered?"
                    ),
                    withheld=withheld,
                )
            if column not in resolved:
                resolved.append(column)
        if len(resolved) > settings.cluster_max_features:
            return ClusterProposal(
                outcome="abstain",
                reason=(
                    f"A clustering is limited to {settings.cluster_max_features} "
                    f"features; {len(resolved)} were given."
                ),
                withheld=withheld,
            )
        selected = resolved
        auto.append("Features: " + ", ".join(c.name for c in selected) + ".")
    else:
        if not available:
            return ClusterProposal(
                outcome="abstain",
                reason="This dataset version has no numeric feature to cluster.",
                withheld=["cluster: no numeric feature."],
            )
        selected = _prefer_measures(available)[: settings.cluster_max_features]
        auto.append(
            "Features: " + ", ".join(c.name for c in selected) + " "
            "(selected from the numeric columns)."
        )

    selected_ids = {c.id for c in selected}
    for column in available:
        if column.id not in selected_ids:
            withheld.append(f"{column.name}: numeric but not a selected feature.")

    # --- k --------------------------------------------------------------
    if n_clusters is not None:
        auto.append(f"Number of clusters fixed at k={n_clusters}.")
    else:
        auto.append(
            "Number of clusters chosen by silhouette score over k in "
            f"[{settings.cluster_min_clusters}..{settings.cluster_max_clusters}]."
        )

    plan = ClusterPlan(
        dataset_version=dv.id,
        features=[c.id for c in selected],
        n_clusters=n_clusters,
        filters=filters or [],
        description=description or "Cluster analysis",
    )

    # Imported here to avoid a planner <-> validator import cycle at import time.
    from .validator import validate_cluster_plan

    issues = validate_cluster_plan(plan, dv, settings)
    errors = [issue for issue in issues if issue.is_error]
    if errors:
        return ClusterProposal(
            outcome="abstain",
            features=plan.features,
            auto_decisions=auto,
            withheld=withheld,
            reason=(
                "The proposed clustering is not runnable: "
                + "; ".join(issue.message for issue in errors)
            ),
        )

    return ClusterProposal(
        outcome="plan",
        plan=plan,
        features=plan.features,
        auto_decisions=auto,
        withheld=withheld,
    )
